"""The fault switches, shared by every request."""

import threading
from collections.abc import Callable
from dataclasses import replace

from core.logging import setup_logger
from external.dto.faults_dto import Faults

logger = setup_logger(__name__)


class FaultBoard:
    """Holds the fault switches in memory, so a restart resets them.

    Requests run on several threads, and each delivery takes its turn off the counters under
    one lock, so two deliveries never both use up the same failure.
    """

    def __init__(self) -> None:
        """Start with every switch at its default."""
        self._faults = Faults()
        self._lock = threading.Lock()

    def take(self) -> Faults:
        """Return the switches for one delivery, counting it off the fail and delay counters."""
        with self._lock:
            now = self._faults
            self._faults = replace(
                now, fail_next=max(0, now.fail_next - 1), delay_next=max(0, now.delay_next - 1)
            )
            return now

    def change(self, apply: Callable[[Faults], Faults]) -> Faults:
        """Replace the switches with `apply` of them, and return the result."""
        with self._lock:
            self._faults = faults = apply(self._faults)
        logger.info(
            "faults_set",
            fail_next=faults.fail_next,
            status=faults.status,
            delay_next=faults.delay_next,
            delay_s=faults.delay_s,
            dedupe=faults.dedupe,
        )
        return faults
