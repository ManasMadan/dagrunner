# core/statemachine

The generic state machine every lifecycle in dagrunner is defined with, in the AASM model: a
fixed set of states, named events, and for each event the states it may fire from and the
state it leads to.

A machine is data. It stores its transitions and answers questions about them, and it never
holds or writes a current state. The code that owns a `state` value asks the machine where an
event leads and then writes that with a guarded update. I keep it this way because state hidden
in flags, timestamps and nested conditions is where race bugs live, and because the same
definition then drives the API's `available_actions`, `GET /state-machines` and the diagrams in
`docs/state-machines.md`.

Public names:

- `Transition[S, E](event, sources, target)`: one row of a machine.
- `StateMachine[S, E](name, initial, transitions)`:
  - `target(event, state)` returns where the event leads, or raises `InvalidTransition`;
  - `can_fire(event, state)` and `permitted_events(state)` answer what is allowed;
  - `states`, `events`, `transitions` and `final_states` (the states no event leaves);
  - `describe()` returns the machine as JSON and `to_mermaid()` as a Mermaid diagram.
- `in_order(states)` puts a set of states in the order the enum declares them, for display.
- `InvalidTransition` (`errors/invalid_transition_error.py`): a `StateMachineError` of type
  `invalid_transition`; it carries `machine`, `event`, `state` and `permitted`, and says all
  four in its message. Like every `BaseError` it pickles and copies with those attributes.
- `InvalidMachineDefinition` (`errors/invalid_machine_definition_error.py`): raised when a
  machine is built from a table that cannot be what was meant.
- `StateMachineError` (`errors/base_error.py`): the base of both.

Every member of the state enum is a state of the machine. One event may have several rows.
Building a machine raises `InvalidMachineDefinition` for a row with no source states, for an event that
leads two ways from the same state, and for a state that no chain of events reaches from the
initial one.

`transition.py` holds `Transition` and `state_machine.py` holds `StateMachine`. The package
imports only `core.types` (for the `JsonObject` that `describe()` returns) and `core.errors`.

Extending it: a new lifecycle is a new pair of `StrEnum`s and a new `StateMachine` built from
rows. A new state or event in an existing machine is a new enum member and a new row; no logic
here changes. After either, run `make state-docs`.
