"""The body of `POST /runs/{run_id}/approval`."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from modules.runs.schemas.storable_text import NamedText, StorableText


class ApprovalBody(BaseModel):
    """A human's decision on a paused run."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"decision": "approve", "decided_by": "ana", "comment": "looks right"}]
        },
    )

    decision: Literal["approve", "reject"]
    decided_by: NamedText
    comment: StorableText | None = None
