"""The body of `POST /runs/{run_id}/approval`."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from modules.runs.schemas.storable_text import NamedText, StorableObject, StorableText


class ApprovalBody(BaseModel):
    """A human's decision on a paused run.

    `response` is any JSON object the approver wants the paused node to read, such as an edited
    reply. The platform stores it with the approval and never looks inside; a reject ignores it.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"decision": "approve", "decided_by": "ana", "comment": "looks right"}]
        },
    )

    decision: Literal["approve", "reject"]
    decided_by: NamedText
    comment: StorableText | None = None
    response: StorableObject | None = None
