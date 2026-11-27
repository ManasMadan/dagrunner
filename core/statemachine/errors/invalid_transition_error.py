"""The error a state machine raises when an event is not permitted."""

from enum import StrEnum

from core.statemachine.errors.base_error import StateMachineError


class InvalidTransition(StateMachineError):
    """An event was fired in a state it may not fire from.

    It names the machine, the event, the state, and the events that are permitted in that
    state, so whoever reads it knows what could have been done instead.
    """

    type = "invalid_transition"
    machine: str
    event: StrEnum
    state: StrEnum
    permitted: frozenset[StrEnum]

    def __init__(
        self, machine: str, event: StrEnum, state: StrEnum, permitted: frozenset[StrEnum]
    ) -> None:
        """Keep the details and build the message from them."""
        self.machine = machine
        self.event = event
        self.state = state
        self.permitted = permitted
        allowed = ", ".join(sorted(permitted)) or "none"
        super().__init__(
            f"{machine}: event '{event}' is not permitted in state '{state}'; "
            f"permitted there: {allowed}"
        )
