"""An error recorded on a run or a step."""

from pydantic import BaseModel


class ErrorView(BaseModel):
    """An error as it was stored: its code, message, permanence, node and traceback."""

    type: str
    message: str
    permanent: bool
    node: str | None
    traceback: str | None
