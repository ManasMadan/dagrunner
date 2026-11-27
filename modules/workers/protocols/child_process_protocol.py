"""A segment's child process, as the worker sees it."""

from typing import Protocol


class ChildProcess(Protocol):
    """A running segment process the worker can watch and stop."""

    def poll(self) -> int | None:
        """Return the exit code once the process has ended, else None."""
        ...

    def terminate(self) -> None:
        """Ask the process, and every process it started, to stop."""
        ...

    def kill(self) -> None:
        """Kill the process and every process it started."""
        ...
