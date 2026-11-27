"""The protocol of one scheduler job."""

from typing import Protocol


class Job(Protocol):
    """Work the scheduler loop runs every `interval_s` seconds.

    The jobs sit in the modules whose operations they call and match this protocol by shape,
    so none of them imports this module. A new job is a new class and one line in
    `apps/scheduler/main.py`.
    """

    @property
    def name(self) -> str:
        """The job's name, as it appears in the logs."""
        ...

    @property
    def interval_s(self) -> float:
        """How long the loop waits between two runs of the job."""
        ...

    def run(self) -> None:
        """Do the job once."""
        ...
