---
paths:
  - "core/statemachine/**"
  - "modules/*/machines/**"
  - "modules/*/enums/**"
  - "modules/runs/services/**"
  - "migrations/**"
---

# State machines

There are two machines (spec section 9): the run, and the worker's supervision of one
segment. Nothing else has a lifecycle.

- Nothing assigns `state`. Code fires a named event through the `Transitioner`, which
  asks the machine for the target state (an event that is not permitted raises
  `InvalidTransition`, naming the event, the state and what is permitted) and writes it as
  one guarded `UPDATE ... WHERE state = <current>`. Losing that race means dropping the
  work, not retrying it.
- Adding a state or an event is new rows in the machine's definition: the event's name,
  the states it fires from, the state it leads to. Then the operation that fires it, the
  history listener's detail if it needs one, a test for each permitted and refused
  transition, and `make state-docs`.
- Hidden state is a bug to fix with states and events: a boolean flag, a timestamp or a
  nullable column read to decide what something is doing, or nested conditions over
  several of them. A column that a state's event sets (`retry_at`, `approval_request`)
  is data that belongs to that state, not a state of its own.
- `docs/state-machines.md` is generated from the definitions; regenerate it with
  `make state-docs` after any change and commit it with the change.
- The supervision outcome is a table lookup from how the segment ended, never branching
  code.
