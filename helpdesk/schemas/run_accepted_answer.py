"""The part of dagrunner's `POST /runs` answer the helpdesk reads."""

from pydantic import BaseModel


class RunAcceptedAnswer(BaseModel):
    """The run a submit created, or the earlier run of the same ticket."""

    run_id: str
