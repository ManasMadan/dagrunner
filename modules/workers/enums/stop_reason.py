"""Why a worker stopped a segment's child process."""

from enum import StrEnum


class StopReason(StrEnum):
    """The reason a `stop` carries; it decides what is recorded for the run."""

    TIMEOUT = "timeout"
    CANCEL = "cancel"
    LOST = "lost"
    SHUTDOWN = "shutdown"
