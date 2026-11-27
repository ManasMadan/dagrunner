"""What a heartbeat tells the worker about the run it holds."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class Heartbeat:
    """What a heartbeat tells the worker.

    `owned` means the segment is still the worker's; then `step_started_at` is when the nodes
    now running started and `node_timeout_s` the shortest of their timeouts, both None between
    nodes. `cancelling` means a cancel was asked for in this segment, so the worker stops the
    child. `lost` means the run moved on without this worker, so it stops the child and records
    nothing.
    """

    status: Literal["owned", "cancelling", "lost"]
    step_started_at: datetime | None
    node_timeout_s: float | None
