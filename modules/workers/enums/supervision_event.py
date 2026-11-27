"""What can happen to a segment's child process while a worker supervises it."""

from enum import StrEnum


class SupervisionEvent(StrEnum):
    """The events of the supervision machine (spec section 9)."""

    CHILD_STARTED = "child_started"
    CHILD_EXITED = "child_exited"
    STOP = "stop"
    CHILD_STOPPED = "child_stopped"
