"""The scheduler job that republishes runs left without a message."""

from collections.abc import Callable


class RepublishJob:
    """Every 15 s, republishes runs left `dispatched` with no message, via `RepublishDispatched`."""

    def __init__(self, republish: Callable[[], object], interval_s: float = 15.0) -> None:
        """Keep `RepublishDispatched.execute` and the interval."""
        self.name = "republish"
        self.interval_s = interval_s
        self._republish = republish

    def run(self) -> None:
        """Republish what is missing."""
        self._republish()
