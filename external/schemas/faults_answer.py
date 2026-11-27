"""What `POST /admin/faults` answers."""

from pydantic import BaseModel


class FaultsAnswer(BaseModel):
    """Every fault switch as it stands after the change."""

    fail_next: int
    status: int
    delay_next: int
    delay_s: float
    dedupe: bool
