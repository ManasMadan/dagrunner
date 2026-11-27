"""The error raised when a state machine is built from a table that cannot be what was meant."""

from core.statemachine.errors.base_error import StateMachineError


class InvalidMachineDefinition(StateMachineError):
    """A machine's table that cannot be what was meant.

    The table has a row with no sources, an event that leads two ways from one state, or a
    state no chain of events reaches. It is raised when the machine is built, at import, so a
    bad table never runs.
    """

    type = "invalid_machine_definition"
    permanent = True
