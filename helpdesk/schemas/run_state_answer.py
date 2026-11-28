"""The part of dagrunner's `GET /runs/{id}` answer the helpdesk decides on."""

from pydantic import BaseModel

from helpdesk.schemas.approval_request_answer import ApprovalRequestAnswer


class RunStateAnswer(BaseModel):
    """The run's state and, while it waits, its review; every other field is ignored here and
    kept whole for the run panel."""

    state: str
    approval_request: ApprovalRequestAnswer | None
