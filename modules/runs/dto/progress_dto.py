"""The latest progress a long node reported."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Progress:
    """The latest `report_progress` call from a long node."""

    node: str
    done: int
    total: int
    note: str | None
    at: datetime
