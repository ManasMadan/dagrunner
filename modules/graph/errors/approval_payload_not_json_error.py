"""The error `request_approval` raises for a payload it cannot store and show."""

from modules.graph.errors.base_error import GraphError


class ApprovalPayloadNotJson(GraphError):
    """The payload given to `request_approval` is not a JSON object."""

    type = "approval_payload_not_json"
    permanent = True

    def __init__(self, detail: str) -> None:
        """Say why the payload was refused."""
        super().__init__(f"an approval payload must be a JSON object: {detail}")
