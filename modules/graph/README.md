# modules/graph

This module is where the platform meets LangGraph. It holds the functions a node calls, the
checkpointer setup and the local runner. Everything that imports LangGraph is imported by its
file path; `modules.graph` itself re-exports only the DTOs, `ProgressSink` and the errors.

A node calls three helpers, each in its own file under `services/`:

- `request_approval(payload)` checks the payload is a JSON object, pauses the run with
  LangGraph's `interrupt`, and returns the `ApprovalDecision` it is resumed with. Only an
  approval ever comes back: a reject ends the run at the platform, and anything else raises
  `InvalidDecision`.
- `report_progress(done, total, note=None)` hands a `Progress` for the running node to the
  segment's `ProgressSink`, refusing numbers that describe no progress (`InvalidProgress`).
- `run_context()` returns a `RunContext`: run ID, tenant ID, workflow, node, attempt and a
  logger that names them, with `idempotency_key` (`"{run_id}:{node}"`, the same on every
  attempt) and `fault_point(name)`, which ends the process with exit code 70 when `FAULTS`
  lists `"<workflow>.<node>:<name>@<attempt>"`.

They find the segment through `segment_bound(binding)`, which sets a `SegmentBinding` in a
context variable for the block. LangGraph copies the caller's context into the threads it
runs nodes and tasks on, so every node and task of the stream sees it, and a nested binding
gives way to the outer one when its block ends. Outside a binding, or outside a node, every
helper raises `NotInSegment`. The node's name comes from LangGraph's
`checkpoint_ns`, whose first part names the node both in the node and in a task it calls.

`open_checkpointer(psycopg_url)` opens LangGraph's `PostgresSaver` on its own connection, and
`setup_checkpoint_tables(psycopg_url)` creates its tables; running it again changes nothing.

`run_locally(build, graph_input, decision, responses=())` runs a whole graph with LangGraph's in-memory
saver and no broker or database, for a manager's `__main__`. It stops at a pause and returns
`awaiting_approval` with the payload when no decision is given, returns `rejected` without
resuming on reject, as the platform does, and resumes as `local` on approve. A graph that pauses
more than once gets the next of `responses` as each approval's `response`, then none once they
run out. Pauses in two
nodes of one step raise `ParallelApprovals`, since one decision cannot answer both. Progress reports
go to the log there.

The extension point is `ProgressSink`: the segment runner implements it to write progress
to the run row.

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
