"""A failed run's last error, as the dead-letter list shows it."""

from pydantic import BaseModel


class ErrorSummary(BaseModel):
    """An error's code, message, permanence and node. The traceback is on the run's detail."""

    type: str
    message: str
    permanent: bool
    node: str | None
