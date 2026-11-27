"""The error recorded when the kernel killed a segment's child for memory."""

from modules.workers.errors.base_error import WorkersError


class OutOfMemory(WorkersError):
    """The cgroup's `oom_kill` counter rose while the child ran.

    It is permanent: the same node on the same pool would need the same memory again.
    """

    type = "out_of_memory"
    permanent = True

    def __init__(self) -> None:
        """Say what happened."""
        super().__init__("the kernel killed the segment process for using too much memory")
