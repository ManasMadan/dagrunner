# modules/workers

This module runs runs on workers. For now it holds the child process's side of a segment
(spec section 12): the worker parent starts `python -m apps.segment.main`, and that process
drives the run's graph until the segment ends, then leaves a report file for the parent.

`SegmentRunner` (`services/segment_runner.py`) does the driving. It loads the run and returns
None at once unless the run is `running` in the segment it was started for. It builds the
graph registered for the run's workflow and version, compiles it with LangGraph's Postgres
checkpointer (the thread ID is the run ID), and asks `decide_input` what to start with: the
run's input when there is no checkpoint, the stored decision when the checkpoint is paused,
and nothing otherwise. `plan_stops` says where to stop: before every node of another pool or
with a limit, except the nodes the segment starts at, and after every limited node. It streams
the graph with those stops and `durability="sync"`, writes `current_nodes` as nodes start and a
`run_steps` row as each finishes, and clears a node's attempt count when it gets through (a
node that paused keeps it). While a node runs, `node` and `attempt` are bound to the log
context, so every line the node logs names them. Every
write is guarded on the segment number; the first one that changes nothing means another
worker owns the run, and the runner stops and returns None. Events for a task inside a node are
skipped. A failure of the graph (building or compiling it, an exception the stream raises, or a
final state that makes no report) is classified and reported as `NodeFailed`, charged to the
one node that was running, or to none when several were. A failure of the runner's own
bookkeeping (reading an event, writing the run, a step or progress) is raised instead, so the
child ends without a report and the parent records that it left none. At the end it reads the checkpoint: two pauses in
one step fail with `multiple_approvals`, one is `Paused`, nodes left to run are `Stopped`, and
otherwise the final state, which must be JSON (`result_not_json` if not), is `Finished`.

`write_report` and `read_report` (`services/segment_report_file.py`) carry the report as JSON,
written through a rename so the parent never reads half of one. `watch_parent`
(`services/parent_watch.py`) ends the child with exit code 71 once its parent, whose PID the
worker passes as `--parent-pid`, is gone; it starts before anything else, so a worker that dies
while the child is still importing is noticed too. A fault point ends the child with 70, through
`os._exit`, so it works from any of LangGraph's threads. Neither leaves a report.

| Name | What it is |
| --- | --- |
| `Stops`, `SegmentInput` | values, in `dto/` |
| `plan_stops`, `decide_input` | rules, in `services/` |
| `WorkersError`, `PausedWithoutDecision`, `MalformedReport`, `ResultNotJson` | errors, in `errors/` |

These are importable from `modules.workers`, which loads no LangGraph. The runner, the report
file and the parent watch are imported by their file paths.

Extending it: the runner takes the `ErrorClassifier` from `modules.retry`, so a different way
of classifying a node's exception is a new class behind that protocol.
