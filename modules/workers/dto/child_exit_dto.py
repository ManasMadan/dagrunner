"""How a segment's child process ended."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ChildExit:
    """How a segment's child process ended.

    `returncode` is negative for a signal. `oom_killed` is true when the cgroup's `oom_kill`
    counter rose while the child ran.
    """

    returncode: int
    oom_killed: bool
