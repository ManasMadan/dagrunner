"""The errors the helpdesk manager defines."""

from managers.helpdesk.errors.base_error import HelpdeskError
from managers.helpdesk.errors.no_decision_error import NoDecision
from managers.helpdesk.errors.no_tool_call_error import NoToolCall
from managers.helpdesk.errors.unguarded_tool_error import UnguardedTool
from managers.helpdesk.errors.unknown_prompt_error import UnknownPrompt
from managers.helpdesk.errors.unusable_response_error import UnusableResponse

__all__ = [
    "HelpdeskError",
    "NoDecision",
    "NoToolCall",
    "UnguardedTool",
    "UnknownPrompt",
    "UnusableResponse",
]
