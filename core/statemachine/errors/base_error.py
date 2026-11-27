"""The base of the errors the state machine raises."""

from core.errors import BaseError


class StateMachineError(BaseError):
    """The base of every error the state machine raises, so a caller can catch them as one."""

    type = "state_machine_error"
