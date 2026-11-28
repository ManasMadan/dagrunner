# modules/runs

Runs, their steps, their approvals and their state history. All four live here because each is
typed by the run's states and events: an approval and a history row are each the record of a
run event (spec section 9), and the run detail lists both.

It holds the run's values, the run machine, the transitioner and the operations on runs:

- `enums/`: `RunState` and `RunEvent`, named exactly as in section 9, with the sets the limits
  and operations count by beside `RunState` (`FINISHED_STATES`, `IN_PROGRESS_STATES`,
  `NODE_SLOT_STATES`); `Trigger` (what created a run) and `StepOutcome` (how one run of a node
  ended; a step is a record, not a state).
- `dto/`, one frozen, slotted dataclass per file: `Run` (every column of the `runs` table),
  `NewRun`, `RunStep`, `Progress`, `ApprovalRequest`, `Resume` (an approved decision and the ID
  of the pause it answers), `ApprovalRecord`, `StateChange`
  and `Heartbeat` (what a heartbeat tells the worker: `owned`, `cancelling` or `lost`);
  and what a segment can end as: `Finished`, `Paused`, `Stopped`, `NodeFailed`,
  `Cancelled`, `Released`. Two files are not dataclasses, and the conventions test lists
  them as exceptions. `RunUpdate` is a `TypedDict` with `total=False`, because a partial
  update has to tell a key left out from a key set to `None`. `segment_outcome_dto.py`
  holds the two unions: `SegmentReport` is what a child process may write, and
  `SegmentOutcome` adds `Cancelled` and `Released`, which only the worker parent knows
  about.
- `machines/run_machine.py`: `RUN_MACHINE`, the run's whole lifecycle, eleven states and
  sixteen events. It is the only place that says where an event leads; nothing assigns a
  state.
- `errors/`: `RunsError`, the base of every error an operation on runs raises, so a caller can catch
  them as one; `DuplicateIdempotencyKey` and `DuplicateScheduleTick`, which the run repository
  raises; `IdempotencyConflict` (a key used again for a different request), `RunNotFound`,
  `DispatchedWithoutTime` (a dispatched run with no dispatch time, which a claim refuses),
  `AwaitingWithoutRequest` (a run awaiting approval with no request, which a decision refuses),
  `RunMovedUnderLock` (a guarded update that changed no row although the run was locked), and
  `ResultTooLarge`, the permanent error a run fails with when its final state is over the result cap.
- `services/`: the `Transitioner`, the only caller of the repository's guarded `transition`.
  `fire(uow, run, event, update, detail=..., segment=...)` asks the run machine where the event
  leads (raising `InvalidTransition` if it may not fire), writes the change as one guarded update
  and, only when a row changed, tells each `StateChangeListener` inside the same transaction. It
  returns None when another writer moved the run first or the segment is stale. `HistoryListener`
  writes the `state_history` row, so history and state commit or roll back together;
  `runs_module.build_transitioner` always puts it first. `RunCreator.create(uow, new)` is the one
  place a run row is made, inside the caller's transaction, and tells each `RunCreatedListener`;
  given `new_traceparent`, it gives a run that arrives without a trace a new one. `SubmitRun`
  resolves the version (the named one, else the latest; `UnknownWorkflow` or `UnknownVersion`
  otherwise), returns the first run for a repeated idempotency key with the same request and raises
  `IdempotencyConflict` for a different one, creates the run to start at the version's entry
  nodes, commits, and then calls
  `admit(workflow_name)`. The request hash is the SHA-256 of the workflow, the version as sent and
  the input, as canonical JSON. Two first submits with one key race to the unique index; the loser
  goes again, finds the winner's run and is answered as a repeat.
- `services/`, the worker's three operations. `ClaimRun` fires `claim` only for a `dispatched` run
  on the caller's pool, so a late copy of a message on a pool the run has left claims nothing; the
  segment rises by one, and the event's detail carries the worker and how long the run waited on
  the queue. `HeartbeatRun` stamps `heartbeat_at` only while the run is `running` in the worker's
  segment and answers `owned` (with the step's start and the shortest timeout of the nodes
  running), `cancelling` (a cancel in this segment) or `lost`. `CompleteSegment` locks the run,
  returns None for a stale segment, and fires the event `event_for(state, outcome, will_retry)`
  picks from the outcome table of section 9, guarded on the segment. A result over
  `result_max_bytes` (UTF-8 bytes of JSON) fails as `result_too_large`, and a hand-off whose next
  nodes break the step rule fails with the rule's code; neither is a node's fault, so they write
  no step and charge no attempt. `succeed` clears an earlier error. A node failure charges one attempt to the named node, else
  the nodes running, writes a `failed` step for each, and asks the `RetryPolicy` (with the first
  charged node's settings) whether to wait or fail. A failure with no node running charges the
  segment instead (`segment_attempts`, under the settings of the segment's first node) and
  writes no step, because the nodes the segment started at may already have finished; a
  hand-off or a pause clears that count. In
  `cancelling` every outcome is `confirm_cancel` and nothing else is stored. Every event clears
  `current_nodes`, `step_started_at` and `progress`. After the commit it calls `dispatch()`, and
  `admit(workflow_name)` when the run left "in progress"; a failure in either is logged and passed
  over, because the scheduler's backup job admits and dispatches anyway. `pinned_snapshot` reads the run's
  workflow version, raising `UnknownVersion` when it is missing.
- `services/`, the three commands a person gives a run. Each reads the run `FOR UPDATE`, so two
  callers go one after the other and the second meets the new state; `fired_under_lock` turns the
  transitioner's None, which a held lock rules out, into `RunMovedUnderLock`. `DecideApproval`
  fires `approve` (storing the decision as `resume`, with the ID of the pause it answers, for
  the next segment to hand the graph) or
  `reject` (which ends the run; the graph is never resumed), clears the request, and writes an
  `ApprovalRecord` from it. A run awaiting approval with no request raises
  `AwaitingWithoutRequest` before any event is fired; of an approve and a reject at once exactly one is recorded and the
  other gets `InvalidTransition`. `CancelRun` fires `request_cancel` on a `running` run, whose
  worker then confirms, and `cancel` on any other unfinished one, clearing any approval request so a
  cancelled run shows no gate left to decide. `ReplayRun` fires `replay` on a
  `failed` run, queueing it again and clearing its error, `finished_at` and attempt counts (the segment's too). It
  keeps its next nodes, so it goes back through admission under the run limits like any run and
  the graph resumes at the failed node. A state that does not allow the command raises
  `InvalidTransition`, an unknown run `RunNotFound`. After the commit an approve calls
  `dispatch()`, and a replay and a cancel call `admit(workflow_name)`; a failure there is logged and passed
  over, as in `CompleteSegment`.
- `services/`, the due retries. `RetryDueRuns` fires `retry_due` on each `retry_wait` run whose
  `retry_at` has passed, clearing it, and then calls `dispatch()` if any moved; a failed dispatch
  is logged and passed over, as above. `DueRetriesJob` calls it every second from the
  scheduler; it matches the `Job` protocol of `modules/schedules` by shape, without importing
  it.
- `services/`, the read side. `RunQueries`, behind `RunReader`, reads what the API shows, each in
  one transaction: `detail(run_id)` is a `RunWithRecords` (the run with its steps, approvals and
  history) or `RunNotFound`; `page(filter, limit, cursor)` lists runs newest first;
  `failed_runs(...)` is the same list for `failed` runs only, since that state is the failed-runs
  list; `workflows()` reads every registered snapshot. `available_actions(state)` says which
  `RunAction` (`approve`, `cancel`, `reject`, `replay`, in `enums/`) the run machine permits in
  a state: an action is available when one of its events may fire there, and cancel is
  `cancel` or `request_cancel`.
- `routers/`: the run routes of spec section 17. `runs_router` (submit, list, show, cancel and
  replay), `approvals_router`, `failed_runs_router` and `state_machines_router` (the run machine
  as `RUN_MACHINE.describe()` gives it). Each route parses its request into a schema, calls one
  operation or query, and maps the DTO it gets back to a response schema; it is handed a
  callable that returns the operation, so the app can be built, for its OpenAPI document, with
  nothing behind it. Every error status a route can answer is declared with `Problem`, and the
  202 of a submit links `run_id` to the four operations on one run. `run_views.py` holds what
  the routers share: the DTO-to-schema mapping and paging, which reads `limit + 1` runs so a
  page has a cursor only when more come after it.
- `schemas/`: the HTTP bodies, one pydantic model per file. In: `SubmitBody` and `ApprovalBody`.
  Out: `RunAccepted`, `RunSummary`, `RunPage`, `RunDetail` (with `ErrorView`, `StepView`,
  `ProgressView`, `ApprovalRequestView`, `ApprovalView` and `HistoryEntry`), `FailedRun` and
  `FailedRunPage` (whose errors are `ErrorSummary`, without the traceback the detail keeps).
  `storable_text.py` holds the text and JSON types a request may carry: no NUL character, no NaN
  or infinity, and at most 255 characters for a name that goes into an index (`ShortName`: the
  workflow, the tenant and the idempotency key). Postgres would refuse each, and a request
  carrying one must be a 422, not a 500.
- `models/`: the `runs`, `run_steps`, `approvals` and `state_history` tables (`RunModel`,
  `RunStepModel`, `ApprovalModel`, `StateHistoryModel`).
- `repositories/`: `PostgresRunRepository`, `PostgresRunStepRepository`,
  `PostgresApprovalRepository` and `PostgresHistoryRepository`, each behind its protocol in
  `protocols/`, and `run_codecs.py` for the JSON columns. They return the DTOs above, never a
  model.
- `protocols/`: `StateChangeListener` and `RunCreatedListener`, `RunReader`, the four repository
  protocols and `RunsUnitOfWork` (`runs`, `steps`, `approvals`, `history`, `workflows`) with
  `RunsUnitOfWorkFactory`; `RunFilter` in `dto/` says which runs a listing returns.

What the run repository promises:

- A state change is one guarded `UPDATE ... WHERE state = <expected>`, and also
  `AND segment = <n>` when a segment is given. `transition` returns None when the guard failed,
  which is how the loser of a race finds out. Only the transitioner calls it.
- `update_owned` writes a running run's progress and heartbeat only while it is `running` in
  the caller's segment, so a worker presumed dead changes nothing.
- The `select_*` methods take the oldest rows first with `FOR UPDATE SKIP LOCKED`, so two
  schedulers never pick the same run.
- `insert` runs inside a savepoint. The unique indexes on (`tenant_id`, `idempotency_key`) and
  on (`workflow_name`, `schedule_name`, `schedule_fire_at`) for cron runs settle races, and a
  duplicate raises `DuplicateIdempotencyKey` or `DuplicateScheduleTick` by the index's name
  while the caller's transaction carries on.
- `list` pages on the run ID, which is a UUIDv7 and so creation order.
- Reads of runs refresh the session's copy of each row, because a guarded update earlier in the
  same unit of work may have changed it. Steps, approvals and history are never changed after
  they are written.
- An error on a run or a step is stored as the five fields of `BaseError` and comes back as a
  plain `BaseError` with those fields, which compares equal to the one stored. The subclass it
  was raised as is not kept: nothing after the fact needs more than the five fields.

The dataclasses are frozen, but only shallowly. A field typed `Mapping` or holding JSON is
still a plain `dict` underneath, and because of those fields the values cannot be hashed. No
code mutates one: to change a value, build a new one with `dataclasses.replace`. `NodeFailed`
raises `InvalidEntity` when its `node` and its error's `node` are both set and differ; its own
`node` is the one the failure is charged to.

`RunUpdate` has no `state` key on purpose. A run's state only changes by firing an event on the
run machine through the transitioner.

The values, the errors, `RunFilter`, `RunQueries`, `RunAction`, `available_actions` and the
protocols are importable from `modules.runs`, which loads no heavy library. Models,
repositories, routers and schemas are imported by their file path.

Extending it: something that must happen with every state change (a metric, an audit) is a new
`StateChangeListener` passed to `build_transitioner`, and the same for created runs with a
`RunCreatedListener` passed to `RunCreator`; nothing in the transitioner changes. A new command on a
run is a new `RunEvent` member, a new row in `run_machine.py` and a new operation in `services/`
that fires it; then `make state-docs`. A new column is a new field on `Run`, a column on `RunModel`,
a new migration and, if an event may set it, a new key on `RunUpdate` (a JSON column also gets an
adapter in `run_codecs.py`). A new query is a method on the protocol and on its Postgres class. A
new kind of segment ending is a new DTO added to one of the two unions. A new route is a function
in a router that maps a DTO to a schema, and the app includes its router once.
