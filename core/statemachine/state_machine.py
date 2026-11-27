"""The generic state machine, in the AASM model: states, named events and their transitions.

A machine is data. It stores its transitions and answers questions about them; it never holds
a current state and never writes one. Whoever owns a `state` value asks the machine for the
target of an event and writes it with a guarded update.
"""

from collections.abc import Iterable
from enum import StrEnum

from core.statemachine.errors.invalid_machine_definition_error import InvalidMachineDefinition
from core.statemachine.errors.invalid_transition_error import InvalidTransition
from core.statemachine.transition import Transition
from core.types import JsonObject, JsonValue


class StateMachine[S: StrEnum, E: StrEnum]:
    """A fixed set of states and the named events that move between them.

    Every member of the state enum is a state of the machine. An event may appear in more
    than one transition, as long as no state is a source of the same event twice: from one
    state, one event always leads to exactly one place.
    """

    def __init__(self, name: str, initial: S, transitions: Iterable[Transition[S, E]]) -> None:
        """Build the machine, refusing a table that cannot be what was meant.

        It raises `InvalidMachineDefinition` for a transition with no source states, an event
        that would lead two ways from one state, and a state that no chain of events reaches
        from `initial`.
        """
        self._name: str = name
        self._initial: S = initial
        self._states: tuple[S, ...] = tuple(type(initial))
        self._transitions: tuple[Transition[S, E], ...] = tuple(transitions)
        self._targets: dict[tuple[E, S], S] = {}
        for transition in self._transitions:
            if not transition.sources:
                msg = f"{name}: event '{transition.event}' has no source states"
                raise InvalidMachineDefinition(msg)
            for source in transition.sources:
                key = (transition.event, source)
                if key in self._targets:
                    msg = (
                        f"{name}: event '{transition.event}' is defined twice from state '{source}'"
                    )
                    raise InvalidMachineDefinition(msg)
                self._targets[key] = transition.target
        reachable = self._reachable()
        unreachable = [s for s in self._states if s not in reachable]
        if unreachable:
            msg = (
                f"{name}: states not reachable from '{initial}': "
                f"{', '.join(str(s) for s in unreachable)}"
            )
            raise InvalidMachineDefinition(msg)

    @property
    def name(self) -> str:
        """The machine's name, used in errors and in the docs."""
        return self._name

    @property
    def initial(self) -> S:
        """The state a new instance starts in."""
        return self._initial

    @property
    def states(self) -> tuple[S, ...]:
        """Every state, in the order the state enum declares them."""
        return self._states

    @property
    def events(self) -> tuple[E, ...]:
        """Every event, in the order the transitions first name them."""
        return tuple(dict.fromkeys(t.event for t in self._transitions))

    @property
    def transitions(self) -> tuple[Transition[S, E], ...]:
        """The transitions, in the order they were given."""
        return self._transitions

    @property
    def final_states(self) -> frozenset[S]:
        """The states no event leaves."""
        return frozenset(s for s in self._states if not self.permitted_events(s))

    def target(self, event: E, state: S) -> S:
        """Return where `event` leads from `state`, or raise `InvalidTransition`."""
        found = self._targets.get((event, state))
        if found is None:
            raise InvalidTransition(
                self._name, event, state, frozenset[StrEnum](self.permitted_events(state))
            )
        return found

    def can_fire(self, event: E, state: S) -> bool:
        """Say whether `event` is permitted in `state`."""
        return (event, state) in self._targets

    def permitted_events(self, state: S) -> frozenset[E]:
        """Return the events that may fire from `state`."""
        return frozenset(event for event, source in self._targets if source == state)

    def describe(self) -> JsonObject:
        """Return the machine as JSON: its states, final states, events and transitions."""
        return {
            "name": self._name,
            "initial": str(self._initial),
            "states": self._names(self._states),
            "final_states": self._names(self.in_order(self.final_states)),
            "events": self._names(self.events),
            "transitions": [
                {
                    "event": str(t.event),
                    "from": self._names(self.in_order(t.sources)),
                    "to": str(t.target),
                }
                for t in self._transitions
            ],
        }

    def to_mermaid(self) -> str:
        """Return the machine as a Mermaid state diagram, one arrow per source of each event."""
        lines = ["stateDiagram-v2", f"    [*] --> {self._initial}"]
        lines.extend(
            f"    {source} --> {t.target}: {t.event}"
            for t in self._transitions
            for source in self.in_order(t.sources)
        )
        lines.extend(f"    {state} --> [*]" for state in self.in_order(self.final_states))
        return "\n".join(lines) + "\n"

    def _reachable(self) -> set[S]:
        """Return every state some chain of events leads to from the initial state."""
        reached = {self._initial}
        frontier = [self._initial]
        while frontier:
            state = frontier.pop()
            for (_, source), target in self._targets.items():
                if source == state and target not in reached:
                    reached.add(target)
                    frontier.append(target)
        return reached

    def in_order(self, states: frozenset[S]) -> tuple[S, ...]:
        """Put a set of states in the order the state enum declares them, for display."""
        return tuple(s for s in self._states if s in states)

    @staticmethod
    def _names(members: Iterable[StrEnum]) -> list[JsonValue]:
        """Turn enum members into a JSON list of their values."""
        return [str(m) for m in members]
