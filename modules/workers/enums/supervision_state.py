"""Where a worker is in supervising one segment."""

from enum import StrEnum


class SupervisionState(StrEnum):
    """The states of the supervision machine (spec section 9), held in the worker's memory."""

    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    DONE = "done"
