"""The only way a guarded tool runs: an admin's approval inside the call itself.

The approval is asked for here, right before the side effect, not by the LLM or by a routing
decision, so a prompt injection that makes the LLM call `issue_refund` still reaches the admin
and cannot run on its own. The task that calls the external service is private to this module,
and nothing else in the manager builds an external client.
"""

from langgraph.func import task
from pydantic import TypeAdapter, ValidationError

from core.types import JsonObject
from managers.helpdesk.errors import UnguardedTool, UnusableResponse
from managers.helpdesk.schemas import (
    CustomerRepliedResponse,
    ExternalAnswer,
    PauseContext,
    ToolDecisionResponse,
    ToolOutcome,
    ToolRequest,
    ToolResponse,
)
from managers.helpdesk.settings import external_client
from managers.helpdesk.tools.tool import Tool
from modules.graph.services.request_approval import request_approval
from modules.graph.services.run_context import run_context

_RESPONSE = TypeAdapter[ToolResponse](ToolResponse)
_JSON_OBJECT = TypeAdapter[JsonObject](JsonObject)
# No response, as the local runner sends, is not an approval: the tool does not run.
_NO_RESPONSE = ToolDecisionResponse(type="tool_decision", approve=False)


def execute_guarded(
    tool: Tool, args: JsonObject, context: PauseContext, ticket_id: str, key: str
) -> ToolOutcome:
    """Pause for the admin's decision on this call, and run the tool only on an approve.

    Only `{"type": "tool_decision", "approve": true}` runs it, at the external service under
    `{key}:run`; a decline, no response, or a customer reply leaves it unrun. Raises
    `UnguardedTool` for a tool that is not guarded and `UnusableResponse` for any other
    response.
    """
    if not tool.guarded:
        raise UnguardedTool(tool.name)
    request: ToolRequest = {
        "kind": "tool",
        "turn": context["turn"],
        "customer_messages": context["customer_messages"],
        "classification": context["classification"],
        "tool": tool.name,
        "label": tool.label,
        "args": args,
    }
    approval = request_approval(_JSON_OBJECT.validate_python(request))
    response = _read_response(approval["response"])
    decided_by = approval["decided_by"]
    if isinstance(response, CustomerRepliedResponse):
        return {
            "outcome": "customer_replied",
            "decided_by": decided_by,
            "reference": None,
            "thread": response.thread,
        }
    if not response.approve:
        return {"outcome": "declined", "decided_by": decided_by, "reference": None, "thread": None}
    reference = _call_external(tool.name, args, ticket_id, f"{key}:run").result()
    return {"outcome": "done", "decided_by": decided_by, "reference": reference, "thread": None}


def _read_response(response: JsonObject | None) -> ToolDecisionResponse | CustomerRepliedResponse:
    """Parse the approval's response; None is a decline."""
    if response is None:
        return _NO_RESPONSE
    try:
        return _RESPONSE.validate_python(response)
    except ValidationError as error:
        raise UnusableResponse(str(error)) from error


@task
def _call_external(name: str, args: JsonObject, ticket_id: str, key: str) -> str:
    """Carry out an approved action at the external service, and return its reference.

    The fault point comes after the service has answered and before this task's result is
    saved, which is the window where a crash makes the next attempt call again; the key makes
    the service answer that repeat with the first delivery.
    """
    response = external_client().post(
        "/deliveries",
        json={"tool": name, "ticket_id": ticket_id, "args": args},
        headers={"Idempotency-Key": key},
    )
    response.raise_for_status()
    answer = ExternalAnswer.model_validate_json(response.content)
    run_context().fault_point("after_action")
    return answer.delivery_id
