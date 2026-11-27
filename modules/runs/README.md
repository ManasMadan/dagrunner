# modules/runs

Runs, their steps, their approvals and their state history. All four live here because each is
typed by the run's states and events: an approval and a history row are each the record of a
run event (spec section 9), and the run detail lists both.

For now it holds the run's values and the run machine:

- `enums/`: `RunState` and `RunEvent`, named exactly as in section 9, with the sets the limits
  and operations count by beside `RunState` (`FINISHED_STATES`, `IN_PROGRESS_STATES`,
  `NODE_SLOT_STATES`); `Trigger` (what created a run) and `StepOutcome` (how one run of a node
  ended; a step is a record, not a state).
- `dto/`, one frozen, slotted dataclass per file: `Run` (every column of the `runs` table),
  `NewRun`, `RunStep`, `Progress`, `ApprovalRequest`, `ApprovalRecord` and `StateChange`;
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
- `errors/base_error.py`: `RunsError`, the base of every error an operation on runs raises,
  so a caller can catch them as one.

The dataclasses are frozen, but only shallowly. A field typed `Mapping` or holding JSON is
still a plain `dict` underneath, and because of those fields the values cannot be hashed. No
code mutates one: to change a value, build a new one with `dataclasses.replace`. `NodeFailed`
raises `InvalidEntity` when its `node` and its error's `node` are both set and differ; its own
`node` is the one the failure is charged to.

`RunUpdate` has no `state` key on purpose. A run's state only changes by firing an event on the
run machine through the transitioner.

Everything above is importable from `modules.runs`, which loads no heavy library.

Extending it: a new command on a run is a new `RunEvent` member, a new row in
`run_machine.py` and a new operation in `services/` that fires it; then `make state-docs`. A
new column is a new field on `Run` and, if an event may set it, a new key on `RunUpdate`. A new
kind of segment ending is a new DTO added to one of the two unions.
