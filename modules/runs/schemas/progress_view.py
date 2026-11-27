"""How far a long node has got."""

from datetime import datetime

from pydantic import BaseModel


class ProgressView(BaseModel):
    """The latest progress a long node reported."""

    node: str
    done: int
    total: int
    note: str | None
    at: datetime
