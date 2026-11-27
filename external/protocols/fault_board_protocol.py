"""What the service needs from wherever the fault switches are held."""

from collections.abc import Callable
from typing import Protocol

from external.dto.faults_dto import Faults


class FaultSwitchboard(Protocol):
    """Hands each delivery its switches and takes changes to them."""

    def take(self) -> Faults:
        """Return the switches for one delivery, counting it off the fail and delay counters."""
        ...

    def change(self, apply: Callable[[Faults], Faults]) -> Faults:
        """Replace the switches with `apply` of them, and return the result."""
        ...
