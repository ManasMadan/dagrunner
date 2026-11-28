"""What a paused node gets back from `request_approval`."""

from typing import Literal, TypedDict

from core.types import JsonObject


class ApprovalDecision(TypedDict):
    """An approval, as the platform resumes a paused node with it.

    It is a `TypedDict` rather than a dataclass because the plan's interface defines it so and
    the managers index it as a dict (`decision["decided_by"]`); LangGraph's `interrupt` checks
    the resume value against it. Only approve appears: a reject ends the run at the platform and
    never reaches the node (spec section 6, point 5). `response` is whatever the approver sent
    with the approval, for the node to read; the platform never looks inside it.
    """

    decision: Literal["approve"]
    decided_by: str
    comment: str | None
    response: JsonObject | None
