"""The scheduler job that admits and dispatches everything waiting, in case a wake-up was lost."""

from collections.abc import Callable


class BackupAdmitDispatchJob:
    """Every second, admits every workflow's queued runs and dispatches the ready ones.

    Each operation asks for the next one after its commit; a process that dies in between
    loses that call, and this job makes it good (spec section 15, lost wake-ups).
    """

    def __init__(
        self,
        admit_all: Callable[[], object],
        dispatch: Callable[[], object],
        interval_s: float = 1.0,
    ) -> None:
        """Keep `AdmitRuns` for every workflow, `DispatchRuns` and the interval."""
        self.name = "backup_admit_dispatch"
        self.interval_s = interval_s
        self._admit_all = admit_all
        self._dispatch = dispatch

    def run(self) -> None:
        """Admit, then dispatch."""
        self._admit_all()
        self._dispatch()
