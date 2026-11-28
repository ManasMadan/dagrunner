# modules/workers

This module runs runs on workers (spec section 12). It has two sides: the worker parent,
which takes runs off its pool's queue and supervises one segment at a time, and the child
process, `apps.segment.main`, which drives the run's graph until the segment ends
and leaves a report file for the parent.

## The worker parent

`RunWorker` (`services/run_worker.py`) claims the run named by a message (a stale message is
acked and dropped), starts the child through a `ChildLauncher`, and looks at it once a second:
it services the broker connection, touches the health file and polls the child. Every
heartbeat interval it calls the heartbeat operation: `cancelling` stops the child for
`cancel`, `lost` for `lost`, heartbeats that keep failing for the heartbeat timeout after the
last good one also mean `lost`, and a node past its timeout, judged on what that heartbeat
said, stops it for `timeout`. A shutdown stops it for `shutdown`. Stopping is SIGTERM to the
child's process group, the cancel grace, then SIGKILL.

The supervision itself is an explicit machine (`machines/supervision_machine.py`): `starting`,
`running`, `stopping`, `done`, moved by `child_started`, `child_exited`, `stop` and
`child_stopped`. What gets recorded is a table, `decide_outcome` (`services/decide_outcome.py`):
a stop reason wins (`cancel` is `Cancelled`, `shutdown` is `Released`, `lost` is nothing,
`timeout` a retryable `timeout`), except that a `Paused` report wins over `shutdown` and
`timeout`, because a child that reported a pause had already exited and LangGraph has saved the
pause; then the child's report as it is, then how the child died
(`out_of_memory` when the cgroup's `oom_kill` counter rose, which `read_oom_kills` reads,
`killed` for another signal, `no_result` otherwise). The outcome goes to the complete
operation and only then is the message acked; any error before that kills the child, is
logged, and rejects the message. The worker talks to `ClaimRun`, `HeartbeatRun` and
`CompleteSegment` through the protocols in `protocols/`.

If the broker connection dies during a segment, the child is left to finish and its outcome is
still recorded, but nothing is acked (the broker has already put the message back, and the
redelivery is dropped as stale); then the loop ends by raising, so the process restarts with a
fresh connection. A failing ack, reject or close is logged and never hides the error that led
to it. A child still there a few seconds after SIGKILL is logged and given up on as killed, and
a report that does not parse is recorded as a retryable `malformed_report` failure.

Each segment, from the child's start to the recorded outcome, runs inside the `segment_span`
the worker is given: it is called with the run's traceparent and yields the context the child
continues, passed as the `TRACEPARENT` environment variable. The worker's app wires
telemetry's `span_in_trace` here; the loop itself never imports telemetry.

`SubprocessLauncher` (`services/subprocess_launcher.py`) starts the child in a new session,
so it leads its own process group and stopping it signals the whole group, even after the
child itself has exited, so whatever it started goes with it. The parent never imports
workflow code.

`PreloadedLauncher` (`services/preloaded_launcher.py`), the default (`SEGMENT_LAUNCHER`),
gives the child the same contract without the 3 s a fresh Python spends importing LangGraph
and the platform. It starts a segment server once (`apps/segment_server/main.py`), which
imports `apps.segment.main` and then runs `serve_forks` (`services/fork_server.py`): a ready
line once the imports are done, which the worker waits for before it takes any run, then one
JSON line per request over a pipe, answered in turn. A start request forks a child that calls
`setsid` before its PID is sent back, so the worker signals its group as before; a poll
request reaps the child if it has ended and returns its exit code. The child's parent is the
server, so `--parent-pid` names the server, and the server leaves as soon as the worker's pipe
closes, which orphans the child as a dead worker always has. If the server dies, the running
child's group is killed and counted as killed, and the next segment starts a new server; a
server that does not answer within the reply timeout is killed too. The server only imports,
and refuses to fork with a second thread, so no connection or thread is shared across a fork.

The worker handles SIGTERM only. SIGINT (Ctrl-C in a terminal) goes to the foreground process
group, which ends the worker at once; the child, in its own group, is not told, but its parent
watch ends it within a second of the worker going.

## The child process

`SegmentRunner` (`services/segment_runner.py`) does the driving. It loads the run and returns
None at once unless the run is `running` in the segment it was started for. It builds the
graph registered for the run's workflow and version, compiles it with LangGraph's Postgres
checkpointer (the thread ID is the run ID), and asks `decide_input` what to start with: the
run's input when there is no checkpoint, the stored decision when the checkpoint is paused at
the pause that decision was given for, and nothing otherwise. A pause with no decision for it
is one the platform never recorded (the worker died after LangGraph saved it and before the
report), so the runner does not stream at all and reports that pause again from the checkpoint. `plan_stops` says where to stop: before every node of another pool or
with a limit, except the nodes the segment starts at, and after every limited node. It streams
the graph with those stops and `durability="sync"`, writes `current_nodes` as nodes start and a
`run_steps` row as each finishes, and clears a node's attempt count when it gets through (a
node that paused keeps it). While a node runs, `node` and `attempt` are bound to the log
context, so every line the node logs names them. Each node's start and finish, a failed one
too, goes to the `NodeListener` the runner is given, which hears `close()` when the stream
ends however it ended; the segment app wires telemetry's `NodeTracer` there. Every
write is guarded on the segment number; the first one that changes nothing means another
worker owns the run, and the runner stops and returns None. Events for a task inside a node are
skipped. Running nodes are tracked by task ID, so a node fanned out with `Send` is one node in
`current_nodes` while any of its tasks runs, each task gets its own step, and the node's attempt
count is cleared only once none of its tasks is still running or has failed. A failure of the graph (building or compiling it, an exception the stream raises, or a
final state that makes no report) is classified and reported as `NodeFailed`, charged to the
one node that was running, or to none when several were. A failure of the runner's own
bookkeeping (reading an event, writing the run, a step or progress) is raised instead, so the
child ends without a report and the parent records that it left none. At the end it reads the checkpoint: two pauses in
one step fail with `multiple_approvals`, one is `Paused` (with the ID LangGraph gave it), nodes
left to run are `Stopped` (each named once, though LangGraph lists a node once per `Send`), and
otherwise the final state, which must be JSON (`result_not_json` if not), is `Finished`.

`ReapDeadWorkers` (`services/reap_dead_workers_service.py`) is the dead-worker check. It reads
the `running` and `cancelling` runs whose heartbeat is older than the timeout in a short
transaction of its own, then completes each through `CompleteSegment`: a `running` run fails
with the retryable `WorkerLost` (`worker_lost`), charged to the nodes it was running, and a
`cancelling` one is confirmed cancelled. Going through `CompleteSegment` means a dead worker is
handled by the same code and the same segment guard as any other outcome, so a worker that was
only slow and reports later changes nothing. A run whose completion raises is logged with its
run ID and passed over, so it cannot stop the other dead workers' runs being recovered.
`DeadWorkerJob` runs it every 5 s in the scheduler.

`write_report` and `read_report` (`services/segment_report_file.py`) carry the report as JSON,
written through a rename so the parent never reads half of one. `watch_parent`
(`services/parent_watch.py`) ends the child with exit code 71 once its parent, whose PID the
worker passes as `--parent-pid`, is gone; it starts before anything else, so a worker that dies
while the child is still importing is noticed too. A fault point ends the child with 70, through
`os._exit`, so it works from any of LangGraph's threads. Neither leaves a report.

## Names

| Name | What it is |
| --- | --- |
| `Stops`, `SegmentInput`, `ChildExit`, `WorkerTimings` | values, in `dto/` |
| `SupervisionState`, `SupervisionEvent`, `StopReason` | enums, in `enums/` |
| `SUPERVISION_MACHINE` | the machine, in `machines/` |
| `plan_stops`, `decide_input`, `decide_outcome` | rules, in `services/` |
| `ReapDeadWorkers`, `DeadWorkerJob` | the dead-worker check and its scheduler job, in `services/` |
| `WorkersError`, `MalformedReport`, `ResultNotJson`, `NoResult`, `OutOfMemory`, `ChildKilled`, `NodeTimedOut`, `WorkerLost` | errors, in `errors/` |

These are importable from `modules.workers`, which loads no LangGraph. The runner, the report
file, the parent watch, the worker loop, the launcher and `read_oom_kills` are imported by
their file paths.

Extending it: the runner takes the `ErrorClassifier` from `modules.retry`, so a different way
of classifying a node's exception is a new class behind that protocol. A different way to run
the child (a container, a remote sandbox) is a new `ChildLauncher` returning a `ChildProcess`.
