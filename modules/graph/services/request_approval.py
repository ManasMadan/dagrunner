"""Pause the run until a human approves (spec section 6, points 5 and 6)."""

from langgraph.types import interrupt
from pydantic import ConfigDict, TypeAdapter, ValidationError

from core.types import JsonObject
from modules.graph.dto.approval_decision_dto import ApprovalDecision
from modules.graph.errors import ApprovalPayloadNotJson, InvalidDecision
from modules.graph.services.run_context import run_context

# Strict, so a tuple or a set does not pass as a list, and without NaN or infinity, which
# JSON cannot hold: the payload is stored on the run and shown by the API.
_PAYLOAD = TypeAdapter[JsonObject](JsonObject, config=ConfigDict(strict=True, allow_inf_nan=False))


def request_approval(payload: JsonObject) -> ApprovalDecision:
    """Pause the run with `payload` for a human, and return their approval once given.

    A reject never comes back here: the platform ends the run instead, so the code after this
    call runs only on approve. Raises `ApprovalPayloadNotJson` for a payload that is not a
    JSON object, `InvalidDecision` if the graph is resumed with anything but an approval, and
    `NotInSegment` outside a node of a segment.
    """
    # This checks there is a node to pause, before LangGraph's own less clear error would.
    run_context()
    try:
        _PAYLOAD.validate_python(payload)
    except ValidationError as exc:
        raise ApprovalPayloadNotJson(str(exc)) from exc
    # `interrupt` validates the resume value against the schema and returns the parsed value.
    try:
        return interrupt(payload, response_schema=ApprovalDecision)
    except ValidationError as exc:
        raise InvalidDecision(str(exc)) from exc
