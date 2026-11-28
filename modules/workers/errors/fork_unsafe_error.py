"""The error the segment server raises rather than fork with more than one thread."""

from modules.workers.errors.base_error import WorkersError


class ForkUnsafe(WorkersError):
    """Something started a thread in the segment server, so forking it is no longer safe.

    A forked child gets only the thread that called fork, with any lock another thread held
    still held, so the server must stay single-threaded.
    """

    type = "fork_unsafe"
    permanent = False

    def __init__(self, threads: int) -> None:
        """Say how many threads there were."""
        super().__init__(f"the segment server has {threads} threads, so it will not fork")
